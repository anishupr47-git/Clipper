# OVERTURN_FINAL.md — Clipper Authoritative Production Remediation & Orchestration Playbook (D -> A)

**Status:** AUTHORITATIVE MASTER SPEC (supersedes `FIX.md` and `OVERTURN.md`).  
**Target Repository:** `AutoClipper` (`clipper`) — `pyproject.toml` `1.0.0-rc1`.  
**Source of Truth:** `review.md` (all 3 stages, 75 `SECURITY.md` v1.0 controls, every `Very High`, `High`, and `Medium` finding).  
**No-Coding Rule:** This document contains zero production code. It is an exact specification and orchestration harness.

---

## Autonomous Execution Mandate & Proceed Directive

> ### ⚡ AUTONOMOUS REMEDIATION PROTOCOL ACTIVATED
> You are the Autonomous Clipper Production Remediation Lead. Your mission is to execute the ENTIRE remediation of AutoClipper (`clipper`) from Grade D to Grade A strictly following this master specification.
> 
> **Mode of Operation:**
> - Run continuously from Phase 0 through Phase 7 and finish with the §D4 Final Grade A Audit.
> - Do NOT pause between phases to ask for confirmation unless a phase hits its 3-attempt retry limit.
> - Follow the non-negotiable rules on every single phase: Read First, Negative Test First, Approved Wrappers Only, 100% Task Completion, Verbatim Output & App Startup Check.
> - Maintain `REMEDIATION_LOG.md` after every phase attempt with verbatim evidence.
> 
> ```
> [ PROCEED: EXECUTE REMEDIATION (PHASE 0 -> PHASE 7 -> FINAL AUDIT) ]
> ```

---

## Part A — Orchestration Invariants & Landmines Resolved

1. **Progressive Compliance Gates:** Banned-pattern checks (§D3 Check 3) enforce newly closed patterns on the phase that eliminates them (plus diff-scanning on earlier phases) so Phase 0 does not fail on Phase 3's `subprocess` backlog.
2. **Cross-Platform Commands (Windows-First):** Every verification gate uses `python -c ...`, `pytest`, `ruff`, `semgrep`, `bandit`, `pip-audit`, and `gitleaks` so commands execute identically on Windows PowerShell/CMD (`.venv\Scripts\python.exe`) and Linux/macOS without GNU `grep`/`find` failures.
3. **AST Import-Graph Verification:** Dead-file checks resolve full dotted package names (`autoclipper.search.api`, `autoclipper.security.paths`, relative imports) so subpackage modules are never falsely flagged.
4. **Tooling Bootstrapped in Phase 0:** `review.md` §3.2 noted `bandit`, `semgrep`, `gitleaks`, and `pytest-cov` were not installed. Phase 0 installs/verifies them up front so Phase 3, 6, and 7 gates never fail on missing binaries.
5. **Loopback Auth & Docker Networking Alignment:**
   - Bootstrap OTP passes exclusively via URL fragment (`#otp=...`) -> `POST /api/session/bootstrap` (exempt from pre-existing cookie, still enforcing `Host`/`Origin`/`Sec-Fetch-Site` + single-use `hmac.compare_digest` OTP) -> sets `HttpOnly; SameSite=Strict; Path=/` cookie (`Secure` only when scheme is `https`) + returns CSRF header token in JSON body -> frontend scrubs fragment via `history.replaceState({}, '', '/')`.
   - Docker Compose publishes strictly `127.0.0.1:8000:8000` on the host; inside the container namespace, `CLIPPER_CONTAINER_MODE=1` permits binding container-local `0.0.0.0:8000` so host loopback forwarding works without exposing any non-loopback host interface.
6. **Quarantine CDR + Single-Pass Alignment:** Untrusted uploads/downloads pass `F3` magic-byte + `ffprobe` codec/dimension checks and quarantine disarm into a clean canonical source once; `cut.py` stream-copies (`-c copy`) from that verified source so `render.py` performs only **one** final layout/caption encode.

---

## Part B — Complete `review.md` Traceability Matrix (100% Coverage)

### B1. Review Findings -> Phase Map
| `review.md` Finding | Severity | Assigned Phase & Task |
| --- | :---: | --- |
| Stage 1 #1: Auth/CSRF bypass (`webapp.py:81-84, 622, 726-746`) | Very High | Phase 1 (1.1) |
| Stage 1 #2: Path traversal upload/preset, symlink, missing `F3` CDR | Very High | Phase 2 (2.1, 2.2) |
| Stage 1 #3: 34 `.innerHTML` XSS sinks, missing CSP/headers, Google Fonts CDN | Very High | Phase 1 (1.3) |
| Stage 1 #4: HTTP wrapper bypass & unhardened `yt-dlp` across 14+ modules | Very High | Phase 3 (3.1, 3.2) |
| Stage 1 #5: Plaintext `CredentialsManager`, IG query token, OAuth PKCE, `A1–A8`, `confirmed=true` | Very High | Phase 4 (4.1, 4.2) |
| Stage 1 #6: >25 raw `subprocess`/`shutil.which` calls, raw OS openers, `launch.bat` quoting | High | Phase 3 (3.3, 3.4) |
| Stage 1 #7: `np.load` pickle (`search/index.py:187, 197`), empty SHA-256s, Ollama digest, plugins | High | Phase 0 (0.1), Phase 3 (3.5) |
| Stage 1 #8: LLM prompt injection, missing `validate_ollama_url` & `"tools": []` | High | Phase 3 (3.5) |
| Stage 1 #9: Unbounded job threads (`R3`), missing rate limits/backoff (`R1–R2`), SQLite `DB1`, `DB3` | High | Phase 4 (4.3), Phase 5 (5.1, 5.2) |
| Stage 1 #10: Disabled `X1` rights gate, missing `PV3` `-map_metadata -1`, `SB1–SB3`, `SC1–SC3`, `OP1–OP2` | High | Phase 2 (2.2, 2.3), Phase 4 (4.4), Phase 7 (7.1–7.3) |
| Stage 1 #11: `/openapi.json` (`N4`), raw error/path leaks (`PV4`, `D2`), `extra="forbid"` (`N3`), test gaps | Medium | Phase 1 (1.2) + Negative Tests (All Phases) |
| Stage 2 #1: Crashes in orphaned modules (`plugins/`, `translation.py`, `sfx.py`, 11+ unused files) | High | Phase 0 (0.1) |
| Stage 2 #2: `pytest` `test_eval.py` collision, `hardware/profiler.py:12` `check_system`, `__version__` / `PATH` | High | Phase 0 (0.2, 0.3) |
| Stage 2 #3: `editor.py` `9:16` hardcoding, caption rerender loss, `webapp.py:799` resume, `trim/api.py:275` | High | Phase 2 (2.1), Phase 5 (5.4) |
| Stage 2 #4: Framing/banner/pipeline/diagnostics/Ollama/weights sprawl & 288 `ruff` + 5 syntax errors | Medium | Phase 0 (0.4), Phase 5 (5.2), Phase 6 (6.1, 6.2) |
| Stage 2 #5: Non-atomic JSON writes & `housekeeping.sweep()` (`L226`) active-job eviction | Medium | Phase 2 (2.1), Phase 4 (4.3), Phase 5 (5.4) |
| Stage 3 #1: Blocking sync FFmpeg/Whisper/OpenCV/HTTP inside `async def` routes | Very High | Phase 5 (5.1) |
| Stage 3 #2–#5: Multi-pass transcode, duplicate audio extraction, 27x LLM hook loop, full-RAM `.read()`/PCM | High | Phase 5 (5.3) |
| Stage 3 #6–#8: Ignored `window_s`, fake `rerank` shuffle, Whisper `ranges` offset bug | High | Phase 5 (5.4) |
| Stage 3 #9–#11: CLI subtitle re-work, stale CTA cache key, search cache, scheduler TZ, `config.py:113` `max_dur` | Medium | Phase 5 (5.4), Phase 6 (6.2) |

### B2. Cross-Phase Dependency Chain
```text
Phase 0 (Baseline, Tooling, Dead Code Purge)
  -> Phase 1 (Auth/CSRF, CSP, DOM XSS, StaticFiles, Error Redaction)
       -> Phase 2 (safe_join, Upload Cap, Quarantine CDR, Rights Gate X1, PV3)
            -> Phase 3 (HTTP/yt-dlp/Subprocess Wrappers, Pickle/Hashes/LLM, .semgrep.yml)
                 -> Phase 4 (SecretsStore, OAuth PKCE, A1-A8, PV1/PV2/PV6, DB1-DB3, OP1-OP2)
                      -> Phase 5 (Async Unblocking, Bounded Queue, R1-R3, Speed & Accuracy)
                           -> Phase 6 (Anti-Bloat Consolidation + >=80% Coverage Gate)
                                -> Phase 7 (OS Sandbox SB1/SB2, Docker SB3, CI/SLSA SC1-SC3)
```
Strict Rule: Never start Phase N until Phase N-1's Protocol Compliance Check returns PASS and merges cleanly.

---

## Part C — Master Phase Specifications (Phase 0 -> Phase 7)

### Phase 0 — Baseline Repair, Security Tooling & Dead Code Purge
Controls & Findings Closed: E1 (import-time PATH), E3 (unsigned plugins deleted), Stage 2 #1, Stage 2 #2, Stage 2 #4 (ruff/syntax).

AGENT RULES REMINDER: (1) Read READ FIRST files before editing. (2) Verify zero live imports before deleting any file. (3) Paste verbatim terminal output; if ANY gate command fails, revert ALL changes and STOP.

READ FIRST:
- pyproject.toml (1–75)
- src/autoclipper/__init__.py (1–31)
- src/autoclipper/hardware/profiler.py (1–30)
- tests/unit/test_eval.py (1–50) and tests/golden/search/test_eval.py (1–50)
- tests/unit/test_cli.py (65–85) and tests/unit/test_shortcut_generator.py (15–25)

Tasks:
- [ ] 0.1 Verify/Install Dev Security Tooling: Ensure pytest, pytest-cov, ruff, bandit, semgrep, pip-audit, and pip-tools are available in the project .venv (and document/verify gitleaks binary availability). Record exact versions in the completion report.
- [ ] 0.2 Delete Orphaned & Broken Modules (~3,160 LOC): Confirm 0 runtime imports outside the target set, then delete: src/autoclipper/analytics.py, broll.py, layout.py, multispeaker.py, music.py, sfx.py, temporal.py, transitions.py, translation.py, feedback.py, scoring.py, review.py, search/legacy.py, and the entire src/autoclipper/plugins/ directory. Remove unused gradio optional dependency from pyproject.toml if present. Delete any test files whose sole purpose was testing the deleted modules (never delete tests covering live modules).
- [ ] 0.3 Fix pytest Collection Collision: Rename tests/unit/test_eval.py -> tests/unit/test_eval_unit.py. Ensure tests/unit/__init__.py and tests/golden/search/__init__.py exist so pytest tests/ collects cleanly with zero --ignore flags.
- [ ] 0.4 Fix Package Boundary, Version & PATH Mutation (E1): In src/autoclipper/hardware/profiler.py:12, remove root-level import check_system / from check_system import ...; move needed probe helpers cleanly inside src/autoclipper/hardware/. In src/autoclipper/__init__.py:1-31, set __version__ = "1.0.0-rc1" (matching pyproject.toml) and remove all import-time os.environ["PATH"] mutations. Add unit test in tests/unit/test_package_hygiene.py asserting autoclipper.__version__ == "1.0.0-rc1" and that importing autoclipper does not modify os.environ["PATH"].
- [ ] 0.5 Fix All 288 ruff & Python 3.11 Syntax Errors: Fix nested f-string quote errors in tests/unit/test_cli.py:73-74 and tests/unit/test_shortcut_generator.py:19, then resolve every ruff check src tests error to 0.

Phase 0 Verification Gate (ALL must exit 0; revert ALL Phase 0 changes and STOP on any failure):
```bash
python -c "import os; before=os.environ.get('PATH'); import autoclipper; assert autoclipper.__version__=='1.0.0-rc1'; assert os.environ.get('PATH')==before; print('hygiene OK')"
python -c "import pathlib, re, sys; dead=r'\b(analytics|broll|layout|multispeaker|music|sfx|temporal|transitions|translation|feedback|scoring|review|plugins)\b'; hits=[f'{p}:{i}' for p in pathlib.Path('src/autoclipper').rglob('*.py') for i,l in enumerate(p.read_text(encoding='utf-8').splitlines(),1) if re.search(r'^\s*(from\s+autoclipper(\.[a-z_]+)?\s+import|import\s+autoclipper\.)\s*.*'+dead, l)]; assert not hits, hits; print('zero dead imports OK')"
ruff check src tests
pytest tests/ -q
python -c "from autoclipper.webapp import app; print('startup OK')"
```

---

### Phase 1 — Auth, CSRF, DOM XSS & Browser Security Lockdown
Controls & Findings Closed: N2, N3, N4, N5, N6, U1, U2, U3, D2, D3, PV4, PV5, DB2 (constant-time auth); Stage 1 #1, #3, #11.

AGENT RULES REMINDER: (1) Write failing negative tests FIRST and paste failure output before fixing. (2) Use only security/* wrappers. (3) Paste verbatim output; revert ALL Phase 1 changes and STOP if any gate command fails.

READ FIRST:
- src/autoclipper/webapp.py (50–100, 615–635, 718–755, 920–935, 1495–1510, 1630–1670, 1805–1820)
- src/autoclipper/templates/index.html (1–25, 620–645, 1155–1175, 2048–2065, 3045–3060, 3193–3215, 3362–3372, 4120–4135, 4255–4280)
- src/autoclipper/search/api.py (105–205)
- src/autoclipper/config.py (1–40)
- launch.bat (1–90)

Tasks:
- [ ] 1.1 Fail-Closed Auth, Canonical Bootstrap & WS/SSE Upgrade Guard (N2, N5, N6, DB2):
  - Negative tests first (tests/security/test_web_auth_xss.py): Confirm POST /api/run with omitted token returns non-403 before fix; confirm GET /api/jobs unauthenticated returns non-403; confirm wrong Host, Origin, or Sec-Fetch-Site: cross-site is accepted before fix; confirm WS Connection: Upgrade with bad Origin is accepted before fix.
  - Replace if tok and tok != SESSION_TOKEN: (webapp.py:81-84) with a single fail-closed auth middleware covering every /api/* route (GET, POST, PUT, DELETE, PATCH):
    - Allowlist Host: strictly 127.0.0.1:<port> or localhost:<port> -> 403 otherwise.
    - Enforce Origin (if present, must exactly match loopback origin) and Sec-Fetch-Site (must be "same-origin" or "none" — reject "cross-site" and "same-site" with 403).
    - Never emit CORS headers (Access-Control-Allow-*) or Access-Control-Allow-Private-Network.
    - Require both valid autoclipper_session cookie AND valid X-CSRF-Token header on all /api/* routes (exempting only /api/session/bootstrap and /health from cookie+CSRF; /health returns minimal {"status":"ok"} with zero sensitive info).
    - Compare all tokens/OTPs strictly via hmac.compare_digest().
  - Canonical OTP bootstrap:
    - launch.bat opens http://127.0.0.1:8000/#otp=<32-byte urlsafe token> (URL fragment #otp=, never ?otp=, and never passed via insecure argv if avoidable — generate/read via loopback bootstrap endpoint or ephemeral 0600 handshake file).
    - POST /api/session/bootstrap accepts {"otp": "..."} once (single-use, 120s TTL, verified via hmac.compare_digest), sets autoclipper_session cookie (HttpOnly; SameSite=Strict; Path=/; add Secure automatically when request.url.scheme == "https"), and returns {"csrf_token": "..."} in JSON.
    - Frontend JS reads #otp=, calls POST /api/session/bootstrap, stores csrf_token strictly inside an ES module closure (never window, localStorage, sessionStorage, or DOM), and calls history.replaceState({}, '', '/').
    - Remove SESSION_TOKEN from HTML <meta> (webapp.py:622) and window.SESSION_TOKEN (index.html:2052).
  - WebSocket / SSE guard (N5): Add middleware check on Connection: Upgrade and Accept: text/event-stream enforcing Origin + Sec-Fetch-Site + session auth before accept (fail closed on any future WS/SSE route).
- [ ] 1.2 API Boundary Hardening & Error Redaction (N3, N4, PV4, D2):
  - Set openapi_url=None alongside docs_url=None, redoc_url=None in FastAPI(...) (webapp.py:56).
  - Enforce Content-Type: application/json (415 Unsupported Media Type otherwise) on all POST/PUT/PATCH routes with non-empty bodies except explicit media upload endpoints (which accept multipart/form-data / application/octet-stream ONLY with session cookie + CSRF header). Enforce max JSON body size (e.g., 2 MB) and max JSON nesting depth (e.g., 20).
  - Set model_config = ConfigDict(extra="forbid") on all API request Pydantic models (webapp.py, config.py:25 changing extra="ignore" -> "forbid", search/api.py, trim/api.py, scout/api.py).
  - Add global exception handler: log full scrubbed traceback internally with request_id = str(uuid4()); return only {"error": "internal_error", "request_id": request_id} — eliminate all raw exception/Windows path leaks (webapp.py:924, 1500, 1638, 1663, 1810, search/api.py:109, 128, 162, 196).
- [ ] 1.3 Kill DOM XSS, Extract Static Assets & Enforce Strict CSP (U1, U2, U3, D3, PV5):
  - Negative tests first: Assert index.html has 0 .innerHTML, 0 inline on*= attributes, 0 fonts.googleapis references, 0 inline <script>/<style> bodies, and test that <img src=x onerror=alert(1)> title renders strictly as text.
  - Replace all 34 .innerHTML sinks in index.html with textContent / document.createElement DOM builders.
  - Extract <style> (L11) -> src/autoclipper/static/app.css and <script> (L1161) + all 115 on*= handlers -> src/autoclipper/static/app.js (ES module, addEventListener, CSRF token in closure).
  - Mount StaticFiles(directory=Path(__file__).parent / "static") at /static in webapp.py.
  - Remove Google Fonts CDN (L8-12); use system font stack or local /static/fonts/.
  - Add a single response-header middleware attaching to all responses:
    - Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'
    - X-Content-Type-Options: nosniff
    - X-Frame-Options: DENY
    - Referrer-Policy: no-referrer

Phase 1 Verification Gate (ALL must exit 0; revert ALL Phase 1 changes and STOP on failure):
```bash
pytest tests/security/test_web_auth_xss.py tests/security/ -q
python -c "import pathlib, re; h=pathlib.Path('src/autoclipper/templates/index.html').read_text(encoding='utf-8'); assert '.innerHTML' not in h; assert 'googleapis' not in h; assert 'SESSION_TOKEN' not in h; assert not re.search(r'\son[a-z]+\s*=', h, re.I); assert pathlib.Path('src/autoclipper/static/app.js').exists(); assert pathlib.Path('src/autoclipper/static/app.css').exists(); print('UI XSS/CSP/static OK')"
ruff check src tests
python -c "from autoclipper.webapp import app; print('startup OK')"
```

---

### Phase 2 — Path Traversal, Upload Quarantine CDR & Rights Gate
Controls & Findings Closed: F1, F2, F3, F4, R4, R5, PV3, X1; Stage 1 #2, #10 (rights/metadata); Stage 2 #3 (trim/api.py:275), #5 (housekeeping.py:226).

AGENT RULES REMINDER: (1) Negative test first -> confirm fail -> fix -> confirm pass. (2) Only security/* wrappers. (3) Paste verbatim output; revert ALL Phase 2 changes and STOP on failure.

READ FIRST:
- src/autoclipper/webapp.py (625–700, 1628–1645)
- src/autoclipper/ingest.py (155–205, 298–325)
- src/autoclipper/trim/api.py (265–285)
- src/autoclipper/housekeeping.py (158–235)
- src/autoclipper/render.py (665–790)
- src/autoclipper/security/paths.py (1–136)

Tasks:
- [ ] 2.1 Eliminate Raw Path Joins & Symlinks (F1, F2, F4):
  - Negative tests first (tests/security/test_media_quarantine.py + tests/unit/test_trim_api.py): POST multipart upload with filename="../../evil.py" -> expect 400/422; export preset name="../../evil" -> expect rejection; verify trim/api.py resolves work_dir/{video_id}/transcribe.json via safe_join.
  - webapp.py:659: Strip to basename, validate against ^[A-Za-z0-9_.\-]{1,128}$ (reject reserved names/ADS), and resolve via security.paths.safe_join(upload_dir, safe_name) (or UUID filename).
  - webapp.py:1634: Validate preset.name against ^[A-Za-z0-9_-]{1,64}$ and resolve via safe_join(dest_dir, f"{preset_name}.json").
  - trim/api.py:275: Replace Path("transcripts") / req.video_id / "words.json" with safe_join(work_dir, video_id, "transcribe.json") with strict video_id regex validation.
  - housekeeping.py:166, 226: Route all path joins through safe_join; in sweep(), query active job IDs from JobQueue and unconditionally skip _uploads/ and all active job directories.
  - ingest.py:317: Remove os.symlink(...); replace with canonical hardlink (os.link) or shutil.copy2 strictly inside safe_join(job_dir, ...).
- [ ] 2.2 Implement Upload Disk Floor, Streaming Byte Cap & Quarantine CDR (F3, R4, R5, PV3):
  - Negative tests first: Oversized upload -> 413; fake .mp4 with bad magic bytes -> 415; mocked low disk (free < min_free_gb) -> 507; ffprobe failure -> 422 without stderr leak; CDR failure -> 422 + quarantine file deleted.
  - Disk floor (R4): Before upload write or media download, call shutil.disk_usage(work_root); reject with 507 Insufficient Storage if free space would fall below config.min_free_gb.
  - Streaming byte cap (R5): Stream multipart uploads in chunks with running byte counter; abort mid-stream and delete partial file with 413 if exceeding config.max_upload_bytes (default 4 GB).
  - Magic-byte check (before spawning any subprocess): verify first 12 bytes (bytes[4:8] == b"ftyp" for MP4/MOV or bytes[0:4] == b"\x1a\x45\xdf\xa3" for MKV/WebM); reject others with 415 Unsupported Media Type and log quarantine_rejected event.
  - ffprobe validation via security.proc.run: -v error -protocol_whitelist file -print_format json -show_streams -show_format. Enforce allowed containers, allowed codecs (h264, hevc, vp9, av1 video; aac, opus, mp3 audio), stream caps (video <= 1, audio <= 2, 0 attachments/subtitles), dimensions (width <= 7680, height <= 4320, > 0), and duration <= config.max_source_duration_s. Failure -> delete quarantine file, log quarantine_rejected, return 422 (zero stderr leaked).
  - Quarantine CDR transcode via security.proc.run: Disarm untrusted media into a fresh UUID-named file in work/quarantine/ with ffmpeg -nostdin -y -v error -protocol_whitelist file -i <quarantine_in> -map 0:v:0 -map 0:a:0? -map_metadata -1 -map_chapters -1 -sn -dn -c:v libx264 -preset fast -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k <clean_tmp> (or GPU equivalent if configured), atomically os.replace into safe_join(job_dir, f"{uuid}.mp4"), and delete raw quarantine input in a finally block. Non-zero exit -> delete temp files, log quarantine_rejected, return 422.
  - render.py:670-782 (PV3): Add "-map_metadata", "-1" to every FFmpeg output render command.
- [ ] 2.3 Re-Enable Rights Gate (X1): Uncomment and enforce sources.yaml / explicit rights attestation in ingest.py:186-194, 302-309 before any network request; fail closed (403) if missing/unlisted. Add negative test in test_media_quarantine.py.

Phase 2 Verification Gate (ALL must exit 0; revert ALL Phase 2 changes and STOP on failure):
```bash
pytest tests/security/test_files_and_paths.py tests/security/test_media_quarantine.py tests/unit/test_trim_api.py -q
python -c "import pathlib; t=pathlib.Path('src/autoclipper/render.py').read_text(encoding='utf-8'); assert '-map_metadata' in t and '\"-1\"' in t or \"'-1'\" in t; print('PV3 map_metadata OK')"
python -c "import pathlib; hits=[str(p) for p in pathlib.Path('src/autoclipper').rglob('*.py') if 'os.symlink' in p.read_text(encoding='utf-8')]; assert not hits, hits; print('zero symlinks OK')"
ruff check src tests
python -c "from autoclipper.webapp import app; print('startup OK')"
```

---

### Phase 3 — Universal Wrapper Enforcement (HTTP, yt-dlp, Subprocess, Pickle, LLM) & .semgrep.yml
Controls & Findings Closed: N7, P1, P2, P3, P4, P5, V5–V8, M1, M2, M3, L1, S4, E1, E2, E4, E5; Stage 1 #4, #6, #7, #8.

AGENT RULES REMINDER: (1) Negative AST/security tests FIRST -> confirm fail -> fix -> confirm pass. (2) Zero raw subprocess/httpx/requests/urllib.request/shutil.which outside security/. (3) Paste verbatim output; revert ALL Phase 3 changes and STOP on failure.

READ FIRST:
- src/autoclipper/security/http_client.py (1–212) and src/autoclipper/security/proc.py (1–301)
- src/autoclipper/subtitles.py (130–165), src/autoclipper/llm.py (40–125)
- src/autoclipper/api_publishers.py (255–265, 375–385, 478–510, 595–625)
- src/autoclipper/ingest.py (155–175, 220–275), src/autoclipper/cut.py (100–120), src/autoclipper/batch.py (40–60)
- src/autoclipper/candidates.py (35–50), src/autoclipper/commands/parser.py (155–170)
- src/autoclipper/search/index.py (183–205), src/autoclipper/doctor.py (20–55, 110–140), src/autoclipper/setup/executor.py (125–170, 265–285)
- src/autoclipper/safety.py (1–80), launch.bat (45–85)

Tasks:
- [ ] 3.1 Route ALL Outbound HTTP Through security.http_client (N7, R5):
  - Negative test first (tests/security/test_wrapper_enforcement.py): AST scan proving 0 raw httpx.*, requests.*, urllib.request.*, http.client.* calls in src/autoclipper/ outside security/ (confirm fails before fix).
  - Add scoped allowlist tiers in security/http_client.py (no wildcards on arbitrary hosts):
    - Subtitle CDNs (subtitles.py:138, 157): explicit YouTube/Twitch subtitle hosts (.googlevideo.com, .youtube.com, .twitch.tv, .ttvnw.net, .akamaized.net), follow_redirects=False, 1 MB byte cap.
    - Publishing APIs (api_publishers.py:259, 379, 482, 599): explicit YouTube/Google, TikTok, Instagram/Meta, X/Twitter API & upload endpoints; re-validate every Location/upload_url hop via verify_outbound_target before following.
    - Model/Asset Downloads (doctor.py:114, setup/executor.py:132, 141, setup/verify.py:316, 324, setup/wizard.py:202): github.com, api.github.com, objects.githubusercontent.com, huggingface.co, cdn-lfs.huggingface.co, cdn-lfs-us-1.huggingface.co; stream-hash SHA-256 before committing to disk.
    - Scout/Embed/Ollama (scout/twitch.py:118, 140, scout/youtube.py:69, search/embed.py:143, llm.py:57, 97, 117): route through security.http_client (Ollama strictly loopback via validate_ollama_url).
- [ ] 3.2 Harden ALL yt-dlp Call Sites (P4, V5–V8, S4):
  - Negative test first: AST scan asserting 0 direct yt_dlp.YoutubeDL calls outside security/.
  - Update ingest.py:159-172, 224-233, 258-269, cut.py:103-117, and batch.py:45-53: validate URL via validate_media_url(url) -> use only result.canonical_url -> build args via build_hardened_ytdlp_opts (--ignore-config, --no-playlist, --restrict-filenames, --downloader dash,m3u8:native, --no-exec, --no-plugin-dirs, -generic) -> wrap cookies in ephemeral_cookies_file (S4) -> execute via security.proc.run([sys.executable, "-m", "yt_dlp", ...]).
- [ ] 3.3 Route ALL Subprocesses & Binary Lookups Through security.proc (P1, P5, E1, E2, E4):
  - Negative test first: AST scan asserting 0 raw subprocess.run, subprocess.Popen, subprocess.call, subprocess.check_output, shutil.which, os.startfile, webbrowser.open outside security/.
  - Replace all >25 call sites: webapp.py:2107-2112 (file reveal restricted strictly to safe_join(output_dir, ...) via security.proc.run), cli.py:964, diarization.py:201, doctor.py:47, 133, encoders.py:45, features.py:139, fidelity.py:103, 135, 167, housekeeping.py:25, live.py:231, signals.py:51, setup/wizard.py:238, 243, setup/executor.py:274, and check_system.py:128+.
- [ ] 3.4 Harden launch.bat (P5, E5):
  - Fix unquoted %PATH% expansions inside parenthesized if/else blocks (launch.bat:50, 64, 71) using quoted paths and goto labels where needed; verify it works from a directory containing spaces and parentheses (e.g., Clipper (1)).
  - Add tests/unit/test_launch_bat.py checking static quoting invariants (zero unquoted %PATH% inside (...) blocks) and dry-run syntax validation on Windows.
- [ ] 3.5 Fix Pickle (M2), Model/Font SHA-256 (M1, P3), Ollama Digest (M3), ass_escape (P2) & LLM Fencing (L1):
  - search/index.py:187, 197: Change np.load(...) -> np.load(..., allow_pickle=False). Add negative test with pickled .npy payload asserting ValueError.
  - doctor.py:26-29 & setup/executor.py:160: Populate real immutable SHA-256 digests for all fonts/models and fail closed (IntegrityError) if a digest is empty or mismatches. Add tamper negative test.
  - config.yaml & llm.py: Support ollama_model_digest pin (M3, verified on startup when pinned, failing closed on mismatch); call validate_ollama_url(host) in OllamaLLM.__init__ and include "tools": [] in every Ollama payload (L1).
  - candidates.py:39-42 & commands/parser.py:161: Strip/escape <, >, </query>, </passages>, <<<, >>> via html.escape(text, quote=True) inside strict XML fences (<user_query>...</user_query>, <transcript>...</transcript>). Add prompt-injection breakout negative test.
  - Add tests/security/test_ass_escape.py (P2) fuzzing {, }, \, \N, newlines, and filtergraph metacharacters against ass_escape.
- [ ] 3.6 Create .semgrep.yml at Repo Root (SC1, Section C):
  - Define rules banning outside src/autoclipper/security/ (and src/autoclipper/db.py for sqlite3): subprocess.*, os.system, httpx.*, requests.*, urllib.request.*, http.client.*, shutil.which, os.startfile, webbrowser.open, os.symlink, yt_dlp.YoutubeDL, pickle.load(s), torch.load without weights_only=True, yaml.load (non-safe), np.load without allow_pickle=False, eval/exec, verify=False, .innerHTML, dangerouslySetInnerHTML, f-strings in SQL execute(), and ==/!= on variables matching *token*/*secret*/*digest*.

Phase 3 Verification Gate (ALL must exit 0; revert ALL Phase 3 changes and STOP on failure):
```bash
pytest tests/security/test_wrapper_enforcement.py tests/security/test_ass_escape.py tests/security/ tests/unit/test_launch_bat.py -q
semgrep --config .semgrep.yml src/ --error
ruff check src tests
python -c "from autoclipper.webapp import app; print('startup OK')"
```

---

### Phase 4 — Secrets, Account Isolation, DB Hardening, Privacy & Runtime Guards
Controls & Findings Closed: S1, S2, S3, A1–A8, PV1, PV2, PV6, DB1, DB2 (core dumps), DB3, OP1, OP2; Stage 1 #5, #9 (DB/audit), #10 (OP1/OP2).

AGENT RULES REMINDER: (1) Negative test first -> confirm fail -> fix -> confirm pass. (2) Only security/* wrappers + new db.get_connection. (3) Paste verbatim output; revert ALL Phase 4 changes and STOP on failure.

READ FIRST:
- src/autoclipper/api_publishers.py (55–200, 470–535)
- src/autoclipper/webapp.py (2255–2285)
- src/autoclipper/scheduler.py (80–110, 180–210)
- src/autoclipper/job_queue.py (35–55, 150–170)
- src/autoclipper/watch.py (70–90)
- src/autoclipper/publisher.py (1–60)
- src/autoclipper/security/secrets_store.py (1–199)
- src/autoclipper/track.py (1–35), src/autoclipper/diarization.py (1–35)

Tasks:
- [ ] 4.1 Delete CredentialsManager & Implement SecretsStore + OAuth PKCE (S1, S2, S3, A4):
  - Negative tests first (tests/security/test_account_isolation.py): Assert no data/credentials.json is written; assert Instagram requests contain zero access_token= in URL query string; assert 2 accounts never fall back across namespaces.
  - Delete CredentialsManager (api_publishers.py:59-188). Route all token reads/writes strictly through SecretsStore namespaced as clipper:{platform}:{account_id}. If legacy data/credentials.json exists on startup, warn and delete it after migration.
  - Move Instagram access_token (api_publishers.py:477, 525) out of URL query strings into Authorization: Bearer header or POST form body.
  - Implement OAuth 2.0 Authorization Code + PKCE (S3): secrets.token_urlsafe(64) verifier + S256 challenge, server-side state = secrets.token_urlsafe(32) with 5-minute TTL (never in cookie), one-shot 127.0.0.1:0 ephemeral callback listener shut down immediately after exchange, single-use verifier/code, tokens stored exclusively in SecretsStore.
- [ ] 4.2 Account Isolation, Publish Confirm HMAC & Biometric Consent (A1–A8, PV1):
  - Negative tests first: Publish missing account_id -> 400; forged confirmed=true without valid HMAC -> 403; fake who_am_i mismatch -> 403 + audit event; duplicate publish -> 409; biometric run without consent -> 403 consent_required.
  - A1: Every clip/publish/schedule job binds explicitly to account_id at creation (no default fallback; fail closed).
  - A2: Immediately before upload, call platform who_am_i via security.http_client; abort (403) + audit log if returned platform ID != stored expected_platform_id.
  - A3: Replace payload.get("confirmed", False) (webapp.py:2266) with server-minted one-time HMAC token (POST /api/publish/confirm-token) bound to (job_id, account_id, content_hash, expires_at) (5-min TTL, verified via hmac.compare_digest, single-use).
  - A5: Disconnect marks all queued/scheduled posts for that account_id as CANCELLED, then revokes and deletes keyring tokens.
  - A6: Enforce server-side idempotency key sha256(job_id + account_id + content_hash) in SQLite -> reject duplicates with 409 Conflict.
  - A7: Default all uploads to private/draft (YouTube: privacyStatus="private", TikTok: privacy_level="SELF_ONLY", Instagram: published=False where supported); require explicit visibility="public" override inside the confirmed payload.
  - A8: Require explicit first_publish_confirmed=True backed by HMAC confirm token on first publish per (account_id, platform), persisted in DB.
  - PV1: Add biometric consent check in track.py and diarization.py backed by SQLite user_consents table + POST /api/consent/biometric endpoint + UI consent dialog in app.js/index.html.
- [ ] 4.3 Central SQLite Connector, Scheduler Schema, Core-Dump Suppression & Hash-Chained Audit (DB1–DB3):
  - Create src/autoclipper/db.py exposing get_connection(path) executing PRAGMA journal_mode = WAL; PRAGMA busy_timeout = 5000; PRAGMA foreign_keys = ON; PRAGMA trusted_schema = OFF; PRAGMA secure_delete = ON;. Migrate job_queue.py:39-44, 155-159, watch.py:74-78, and scheduler.py:94 (JSON -> scheduled_posts SQLite table) to db.get_connection.
  - Wire a safe no-op stub _run_scheduler_loop(interval_s=30) into FastAPI lifespan (activated in Phase 5.4).
  - Update .semgrep.yml to enforce banning sqlite3.connect outside src/autoclipper/db.py and security/.
  - DB2: Suppress core dumps at startup (resource.setrlimit(RLIMIT_CORE, (0, 0)) on Unix; ctypes.windll.kernel32.SetErrorMode(0x0007) on Windows).
  - DB3: Replace unsigned posts.csv with SQLite audit_log table (id, prev_sha256, event_type, account_id, job_id, content_hash, timestamp, row_sha256). If legacy posts.csv exists on first startup, import/archive it to seed the chain (or log info if absent). Verify chain integrity on startup — tamper breaks visibly and blocks publishing.
- [ ] 4.4 Privacy Retention/Wipe & Runtime Self-Check / Panic (PV2, PV6, OP1, OP2):
  - PV2 & PV6: Default keep_source: false (or enforce data/ and work/ user-only 0700/Windows ACLs + 30-day TTL sweep housekeeping.sweep_expired(max_age_days=30)). Add POST /api/admin/wipe-all-data (auth + HMAC confirm token) wiping jobs, caches, DB rows, and keyring tokens.
  - OP1: Create src/autoclipper/startup_check.py with run_startup_checks() verifying: loopback bind (127.0.0.1, or CLIPPER_CONTAINER_MODE=1 inside Docker), debug=False, user-only data/ ACLs, zero data/credentials.json, audit chain unbroken, and bundled binary SHA-256s. Fail closed (sys.exit(1)). Expose --dry-run-startup CLI flag on python -m autoclipper.webapp.
  - OP2: Add POST /api/admin/panic (auth required, immediate) + "Emergency Lockdown" UI button: kills all child processes, pauses publish queue in DB, rotates session/CSRF secrets, revokes connected OAuth tokens via security.http_client, logs CRITICAL.

Phase 4 Verification Gate (ALL must exit 0; revert ALL Phase 4 changes and STOP on failure):
```bash
pytest tests/security/test_account_isolation.py tests/security/ -q
python -m autoclipper.webapp --dry-run-startup
python -c "import autoclipper.db as db; c=db.get_connection(':memory:'); assert c.execute('PRAGMA trusted_schema').fetchone()[0]==0; assert c.execute('PRAGMA secure_delete').fetchone()[0]==1; print('DB pragmas OK')"
semgrep --config .semgrep.yml src/ --error
ruff check src tests
python -c "from autoclipper.webapp import app; print('startup OK')"
```

---

### Phase 5 — Performance, Zero-Blocking Async, Rate Limits & Accuracy Fixes
Controls & Findings Closed: R1, R2, R3, Stage 2 #3 (editor.py, webapp.py:799), Stage 2 #5 (atomic writes), and all Stage 3 Very High/High/Medium items.

AGENT RULES REMINDER: (1) Negative/regression tests FIRST -> confirm fail -> fix -> confirm pass. (2) Only security/* wrappers + db.get_connection. (3) Paste verbatim output; revert ALL Phase 5 changes and STOP on failure.

READ FIRST:
- src/autoclipper/webapp.py (688–705, 790–810, 1890–1975)
- src/autoclipper/search/api.py (60–85), src/autoclipper/scout/api.py (100–115, 195–215)
- src/autoclipper/cut.py (130–155), src/autoclipper/render.py (190–205, 605–618, 668–695, 775–790)
- src/autoclipper/editor.py (155–170, 300–365, 408–465, 590–610), src/autoclipper/package.py (240–295)
- src/autoclipper/candidates.py (185–215), src/autoclipper/rerank.py (68–80), src/autoclipper/transcribe.py (68–195)
- src/autoclipper/hooks.py (165–180), src/autoclipper/features.py (193–245), src/autoclipper/signals.py (48–125)
- src/autoclipper/api_publishers.py (274–285, 397–410, 502–512, 614–625), src/autoclipper/diarization.py (195–215), src/autoclipper/fidelity.py (208–225)
- src/autoclipper/scheduler.py (183–205), src/autoclipper/config.py (105–125)

Tasks:
- [ ] 5.1 Unblock Async Event Loop & Bounded Persistent GPU Queue (R3, Stage 3 Very High):
  - Negative test first (tests/unit/test_async_routes.py): Verify concurrent heavy job submission beyond queue cap returns 503 with Retry-After, and verify blocking routes don't stall /health.
  - Convert synchronous async def handlers (api_clip_trim, api_clip_reframe, api_manual_clip, api_post_clip_framing, api_post_clip_rerender, api_clip_style, api_clip_save_captions, api_clip_reset_captions, api_clip_waveform, api_search, api_overlay_preview, api_setup_*, api_commands_parse, api_publish_direct, search/api.py:68, scout/api.py:106, 200) to def OR wrap blocking calls in await anyio.to_thread.run_sync(...).
  - Replace unbounded threading.Thread (webapp.py:695) with a bounded worker queue persisted in JobQueue SQLite (max_concurrent_heavy_jobs = 1 configurable up to 2, max_queued_jobs = 20, preserve completed stage artifacts like transcripts on restart, return 503 + Retry-After when full).
- [ ] 5.2 Unified Tiered Rate Limiter & Auth Backoff (R1, R2):
  - Delete all 3 copy-pasted SessionRateLimiter classes (search/api.py, trim/api.py, scout/api.py).
  - Create src/autoclipper/rate_limit.py middleware keyed by session token (never IP): READ_TIER (60/min), WRITE_TIER (10/min), PUBLISH_TIER (sliding window + hard daily cap per platform) returning 429 with Retry-After.
  - Add auth-failure backoff (R2): after 5 invalid token/Host/Origin hits in 60s -> exponential backoff (429 + Retry-After) and emit a single rate-limited security log event (blocks log-flooding DoS).
- [ ] 5.3 Eliminate Multi-Pass Transcoding, Duplicate Extraction, 27x LLM Loop & Full-RAM Buffering:
  - Single-pass render: cut.py:137-149 stream-copies (-c copy) from the verified source instead of re-encoding at -crf 12; render.py performs a single final encode via -ss/-to, removes redundant post-render analyze_loudness decode (L782, reading LUFS during encode via loudnorm/astats), concats normalized CTA without re-encoding when codecs match, and editor.py/package.py use os.link/os.replace instead of full MP4 copies.
  - Shared audio extraction: Create src/autoclipper/audio_utils.py (extract_audio_window(source, start_s, end_s) -> np.ndarray) called once per candidate and shared by features.py:197, 237 and signals.py:51, 117.
  - Batch LLM hook check (hooks.py:169-175): Send candidate hooks per clip in 1 structured JSON Ollama prompt (max <= 3 LLM calls/clip, deterministic fallback on malformed JSON).
  - Chunked streaming: Replace video_f.read() (api_publishers.py:278-279, 401-402, 506-507, 618-619) with 8 MB chunked streaming generators; replace full-VOD stdout=PIPE PCM buffering (diarization.py:201, fidelity.py:214) with chunked file/mmap streaming.
- [ ] 5.4 Fix All Accuracy, Cache & Atomic-Write Bugs:
  - candidates.py:191-208: Re-enable overlapping cfg.window_s / cfg.overlap_s sliding chunks with deduplication (+ unit test with multi-hour transcript).
  - rerank.py:72-73: Replace _ = seed with random.Random(seed).shuffle(items) and restore index mapping (+ unit test tests/unit/test_rerank.py asserting seed 42 vs 43 produces distinct prompt orderings and accurate score remapping).
  - transcribe.py:72-189: Slice audio by ranges before Whisper (or reject invalid ranges cleanly) so word timestamps never drift (+ unit test).
  - editor.py:308, 347, 412, 420, 426, 597 & webapp.py:799: Persist canonical meta.json (extra="forbid", fields: aspect_ratio, banner, cta, reframe_overrides, job_flags); never hardcode "9:16"; preserve banners/CTAs/reframe on caption rerender and job flags on resume.
  - render.py:193-195: Key normalized CTA cache by source SHA-256 prefix (normalized_cta_{sha[:12]}_{tw}x{th}.mp4).
  - scheduler.py:189: Parse aware UTC datetime.fromisoformat(ts).astimezone(timezone.utc) (+ unit test comparing Z vs +00:00 vs -05:00) and activate the Phase 4.3 scheduler poll loop.
  - search/api.py:68: Cache loaded vectors.npy + BM25 index keyed by file mtime.
  - config.py:113: Clamp/validate max_dur against frame_plan bounds.
  - Atomic writes (D2): Use same-directory temp file + fsync + os.replace for all JSON writes in package.py:281, 286 and editor.py:162, 458.

Phase 5 Verification Gate (ALL must exit 0; revert ALL Phase 5 changes and STOP on failure):
```bash
pytest tests/ -q
python -c "import ast, pathlib, sys; probs=[f'{f}:{c.lineno}' for f in pathlib.Path('src/autoclipper').rglob('*.py') for n in ast.walk(ast.parse(f.read_text(encoding='utf-8'))) if isinstance(n, ast.AsyncFunctionDef) for c in ast.walk(n) if isinstance(c, ast.Call) and any(k in ast.dump(c.func) for k in ('subprocess','Popen'))]; assert not probs, probs; print('async routes clean')"
semgrep --config .semgrep.yml src/ --error
ruff check src tests
python -m autoclipper.webapp --dry-run-startup
```

---

### Phase 6 — Anti-Bloat Consolidation & Coverage Gate (~1,900+ LOC Removed)
Controls & Findings Closed: Stage 2 #4 (architectural bloat -> Grade A), Stage 3 #9 (cli.py:135 subtitle reuse).

AGENT RULES REMINDER: (1) Write integration tests covering every merged behavior BEFORE deleting originals. (2) Coverage MUST be >= 80%. (3) Paste verbatim output; revert ALL Phase 6 changes and STOP on failure.

READ FIRST:
- src/autoclipper/framing.py (1–60), streamer_framing.py (1–60), panel_model.py (1–60), track.py (1–60)
- src/autoclipper/banner.py (1–60), banner_overlay.py (1–60)
- src/autoclipper/cli.py (125–155), src/autoclipper/webapp.py (275–315)
- check_system.py (1–60), src/autoclipper/doctor.py (1–60), src/autoclipper/hardware/profiler.py (1–40), src/autoclipper/setup/verify.py (1–60)
- src/autoclipper/safety.py (1–60)

Tasks:
- [ ] 6.1 Unify Framing Engines: Write tests/unit/test_framing.py covering hysteresis smoothing, layout modes, and crop calculation first. Merge framing.py, streamer_framing.py, panel_model.py, track.py (keep biometric consent hook PV1), and inline render.py framing filters into src/autoclipper/framing_engine.py exposing compute_framing_plan(...). Update all callers and delete the 4 superseded files.
- [ ] 6.2 Merge Duplicate Subsystems (integration tests first for each):
  - banner.py + banner_overlay.py -> src/autoclipper/banner_renderer.py (render_banner_overlay(...)); delete both old files.
  - Shared pipeline service: Extract unified pipeline execution into src/autoclipper/pipeline.py consumed by both webapp.py and cli.py so cli.py:135 shares the downloaded YouTube subtitle fast-path (Stage 3 #9).
  - Diagnostics: Merge check_system.py, doctor.py, hardware/profiler.py, and setup/verify.py into src/autoclipper/diagnostics.py (run_diagnostics() -> DiagnosticsReport); remove redundant root check_system.py dependency.
  - Ollama clients & scoring weights: Delete remaining duplicate Ollama clients; route 100% through llm.OllamaLLM (security.http_client). Centralize scoring weights in config.ScoringWeights.
  - Prune safety.py: Remove shims duplicated by src/autoclipper/security/; retain only unique helpers (ass_escape, etc.) with live callers.

Phase 6 Verification Gate (ALL must exit 0; revert ALL Phase 6 changes and STOP on failure):
```bash
ruff check src tests
pytest tests/ --cov=autoclipper --cov-fail-under=80 -q
semgrep --config .semgrep.yml src/ --error
python -m autoclipper.webapp --dry-run-startup
python -c "from autoclipper.webapp import app; print('startup OK')"
```

---

### Phase 7 — OS Containment, Docker & CI/Supply-Chain Hardening
Controls & Findings Closed: SB1, SB2, SB3, N1 (Docker), SC1, SC2, SC3, B3 (Release Gate); Stage 1 #10.

Pre-Check (must pass before editing):
```bash
python -c "import pathlib, sys; assert pathlib.Path('.semgrep.yml').is_file(), 'BLOCKER: .semgrep.yml missing — run Phase 3 first'; print('pre-check OK')"
```

AGENT RULES REMINDER: (1) Negative sandbox/config tests FIRST. (2) Pin every GitHub Action to a real 40-char commit SHA. (3) Paste verbatim output; revert ALL Phase 7 changes and STOP on failure.

READ FIRST:
- src/autoclipper/security/proc.py (1–120)
- docker/Dockerfile.cpu (1–45), docker/Dockerfile.nvidia (1–46), docker-compose.yml (1–56)
- .github/workflows/ci.yml (1–58), pyproject.toml (1–75), scripts/release.py (1–60)

Tasks:
- [ ] 7.1 OS-Level Containment (SB1, SB2):
  - In src/autoclipper/security/proc.py, implement launch_sandboxed(cmd, job_dir) used by ffmpeg and ffprobe:
    - Windows: Launch via Win32 CreateAppContainerProfile / PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES with zero network capabilities (no internetClient / privateNetworkClientServer) and explicit RW ACL grant only to job_dir, or fail-safe fallback to CreateRestrictedToken (DISABLE_MAX_PRIVILEGE) + Job Object (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE + memory cap) when AppContainer creation is blocked by host policy (logging explicit WARNING).
    - Linux: Wrap in bwrap --unshare-net --unshare-uts --ro-bind / / --bind <job_dir> <job_dir> --proc /proc --dev /dev --tmpfs /tmp -- <cmd> (or Landlock + seccomp-bpf), logging WARNING only if bwrap is absent.
    - macOS: Wrap in sandbox-exec -f /dev/stdin <cmd> with (version 1)(deny default)(deny network*)(allow file-read*)(allow file-write* (subpath "<job_dir>")).
  - Add negative test tests/security/test_sandbox.py verifying sandboxed ffprobe cannot read a sentinel file outside job_dir or open an outbound socket.
  - SB2: If internal launcher/worker IPC exists, use Unix Domain Sockets (0600) / Windows Named Pipes with user-only DACL; if Clipper runs single-process with browser-only loopback HTTP, document SB2 formally as N/A (single-process local server) in security/accepted.md.
- [ ] 7.2 Harden Dockerfiles & Compose (N1, SB3):
  - docker/Dockerfile.cpu & docker/Dockerfile.nvidia: Add non-root user (groupadd -r clipper && useradd -r -g clipper -d /app clipper, USER clipper), set ENV CLIPPER_CONTAINER_MODE=1, remove any DEBUG=1, and bind --host 0.0.0.0 only inside container netns (while startup_check.py refuses 0.0.0.0 outside container mode).
  - docker-compose.yml: Publish strictly "127.0.0.1:8000:8000", add cap_drop: ["ALL"], security_opt: ["no-new-privileges:true"], read_only: true, and tmpfs: ["/tmp:size=512m"] (plus explicit non-root writable mounts only for work/ and output/).
- [ ] 7.3 Harden CI, Lockfiles & Release Supply Chain (SC1–SC3, Section D):
  - .github/workflows/ci.yml: Pin every uses: action to its real full 40-char commit SHA, set permissions: contents: read at workflow level, persist-credentials: false on checkout, and run with continue-on-error: false: ruff check src tests, pytest tests/ --cov=autoclipper --cov-fail-under=80 -q, bandit -r src/ -ll, semgrep --config .semgrep.yml src/ --error, pip-audit -r requirements.lock, and gitleaks detect --no-git --source .
  - .github/dependabot.yml: Configure weekly updates for pip and github-actions with cooldown: { default-days: 7 } (SC3). Never ignore security patch updates.
  - .github/CODEOWNERS: Protect /.github/, /pyproject.toml, /requirements.lock, /launch.bat, /SECURITY.md, /src/autoclipper/security/, /src/autoclipper/setup/executor.py, and .semgrep.yml.
  - Generate hash-pinned requirements.lock (pip-compile --generate-hashes pyproject.toml -o requirements.lock).
  - scripts/release.py & release workflow: Generate dist/SHA256SUMS, attach Sigstore / GitHub Artifact Attestations (actions/attest-build-provenance + PyPI Trusted Publishing OIDC, SC1), and add Authenticode / notarization signing hook (SC2).

Final Release Gate (ALL must exit 0; revert ALL Phase 7 changes and STOP on failure):
```bash
ruff check src tests
pytest tests/ --cov=autoclipper --cov-fail-under=80 -q
pip-audit -r requirements.lock
bandit -r src/ -ll
semgrep --config .semgrep.yml src/ --error
gitleaks detect --no-git --source . --exit-code 1
python -c "import pathlib; t=pathlib.Path('docker-compose.yml').read_text(encoding='utf-8'); assert '127.0.0.1:8000:8000' in t and 'no-new-privileges:true' in t and 'ALL' in t; print('Docker hardened OK')"
python -m autoclipper.webapp --dry-run-startup
```

---

## Part D — Orchestrated Execution Architecture

### §D0 — Architecture & Invariants
```text
USER (pastes §D1 Orchestrator Prompt once)
  └─> ORCHESTRATOR AGENT (Pro / High-tier — ZERO coding)
        • Maintains REMEDIATION_LOG.md
        • Spawns ONE Phase Agent at a time on an isolated branch (0 -> 7)
        • Runs §D3 Progressive Protocol Compliance Check on every report
        • PASS -> merge branch into main & spawn next phase
        • FAIL -> rollback branch & re-spawn same phase with failure context (max 2 retries)
        • After Phase 7 -> runs §D4 Final Grade A Audit
```
Invariants: (1) Strictly sequential—never parallel phases. (2) Branch isolation per phase. (3) Merge only on full PASS. (4) Orchestrator writes zero production/test code. (5) Ambiguous report = FAIL.

---

### §D1 — ORCHESTRATOR AGENT PROMPT (Copy-Paste Verbatim)
```text
You are the Clipper Remediation Orchestrator. Your mission is to bring the AutoClipper
(clipper) codebase from Grade D to Grade A by sequentially coordinating Phase Agents
(Phase 0 through Phase 7) strictly according to `OVERTURN_FINAL.md`.

================================================================================
MANDATORY ORCHESTRATOR RULES
================================================================================
1. READ FIRST (in full before spawning any agent):
   - `OVERTURN_FINAL.md` (authoritative master spec)
   - `review.md` (baseline audit findings)
   - `SECURITY.md` (75 controls, Sections A-D)
2. STRICT SEQUENCE: Execute 0 -> 1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 7. Never start
   Phase N until Phase N-1 PASSES §D3 Compliance Check and is merged.
3. ONE AGENT AT A TIME: Spawn exactly ONE Phase Agent using `invoke_subagent`
   with `workspace="branch"`. Never run two phases concurrently.
4. COMPLIANCE CHECK BEFORE MERGE: On receiving a Phase Completion Report, run
   EVERY check in §D3 (using the progressive phase rules in Check 3 & Check 6).
   - PASS -> merge branch into main, log PASS in `REMEDIATION_LOG.md`, spawn next phase.
   - FAIL -> revert/discard branch, log FAIL with exact evidence, re-spawn same phase
     with failure context appended to `PREVIOUS_PHASE_FAILURES`.
5. RETRY CAP: Max 2 retries per phase (3 total attempts). On 3rd consecutive FAIL,
   STOP the entire run and report the exact blocker to the user.
6. NO GUESSING: Missing verbatim terminal output, missing changed-files list, or
   missing negative-test failure evidence = automatic FAIL.
7. ZERO CODE YOURSELF: Never write production code or tests. You only read reports,
   run read-only verification commands, update `REMEDIATION_LOG.md`, manage merges/
   rollbacks, and brief Phase Agents.
8. FINAL GRADE A AUDIT: After Phase 7 merges, execute all 12 checks in §D4 yourself.
   Signal Grade A ONLY if all 12 checks pass.

================================================================================
STARTUP SEQUENCE
================================================================================
Step 1: Read `OVERTURN_FINAL.md`, `review.md`, and `SECURITY.md`.
Step 2: Record base commit via `git status && git log --oneline -5`.
Step 3: Create `REMEDIATION_LOG.md` at repo root using the §D5 template.
Step 4: Spawn Phase 0 Agent using §D2 template with PHASE_NUMBER=0,
        PHASE_TITLE="Baseline Repair, Security Tooling & Dead Code Purge",
        PREVIOUS_PHASE_FAILURES="None", and the verbatim Phase 0 excerpt from Part C.
Step 5: Verify via §D3 -> update `REMEDIATION_LOG.md` -> merge or retry.
Step 6: Repeat through Phase 7, then run §D4 Final Audit and report final verdict.

BEGIN NOW.
```

---

### §D2 — PER-PHASE AGENT PROMPT TEMPLATE
The Orchestrator fills {PHASE_NUMBER}, {PHASE_TITLE}, {PREVIOUS_PHASE_FAILURES}, and {PHASE_SPEC_EXCERPT} (verbatim from Part C) and spawns on workspace="branch".

```text
You are a Phase Agent for the Clipper Production Remediation project.
Assignment: Execute Phase {PHASE_NUMBER} — "{PHASE_TITLE}" ONLY.
Previous failures on this phase: {PREVIOUS_PHASE_FAILURES}

================================================================================
MANDATORY RULES — ANY VIOLATION = IMMEDIATE FAIL & ROLLBACK
================================================================================
1. READ FIRST: Read every file & line range listed in your phase's READ FIRST block
   before writing any test or code. Never guess function signatures.
2. NEGATIVE TEST FIRST: For every security/bug fix, write the failing test FIRST,
   run it, record the exact failure output, THEN write the fix and verify it passes.
3. APPROVED WRAPPERS ONLY: Never introduce raw `subprocess.*`, `httpx.*`, `requests.*`,
   `urllib.request.*`, `http.client.*`, `sqlite3.connect`, `Path / user_input`,
   `shutil.which`, `os.symlink`, `np.load` without `allow_pickle=False`, `==`/`!=` on
   secrets/tokens, direct `yt_dlp.YoutubeDL`, `os.startfile`, or `webbrowser.open`
   outside `src/autoclipper/security/` (and `db.py` for SQLite).
4. FULL VERBATIM OUTPUT: Run every command in your Verification Gate and paste the
   EXACT terminal output. No summaries or truncation.
5. GREEN GATE OR ROLLBACK: If ANY verification command fails, fix and re-run until
   ALL exit 0. If genuinely blocked, revert ALL changes in your branch and report
   Status: BLOCKED with exact evidence. Never report partial success as COMPLETE.
6. NO DEAD FILES OR COMMENTED-OUT CODE: Leave a clean import graph.
7. APP MUST START: Always run `python -c "from autoclipper.webapp import app; print('startup OK')"`.

================================================================================
PHASE SPECIFICATION
================================================================================
{PHASE_SPEC_EXCERPT}

================================================================================
REQUIRED COMPLETION REPORT (FINAL MESSAGE FORMAT)
================================================================================
## Phase {PHASE_NUMBER} Completion Report
**Status:** COMPLETE | BLOCKED
**Changed files:**
- `path/to/file.py` — one-line reason
**Deleted files:**
- `path/to/deleted.py` — one-line reason (or `None`)
**New files created:**
- `path/to/new.py` — one-line reason (or `None`)
**Negative Test Evidence:**
| Task | Test `file:line` | Failed Before Fix? (2-line error) | Passed After Fix? |
| --- | --- | --- | --- |
| {N}.1 | ... | YES: `...` | YES |
**Verbatim Verification Gate Output:**
```text
[EXACT TERMINAL OUTPUT OF EVERY GATE COMMAND]
```
**Task Checklist:**
- [x] {N}.1 — ...

STOP after submitting this report. Do not start the next phase.
```

---

### §D3 — ORCHESTRATOR PROGRESSIVE PROTOCOL COMPLIANCE CHECK
Run Checks 1–6 on the agent's branch before merging. Every applicable check must **PASS**.

#### Check 1 — Report Completeness
- `Status` is `COMPLETE` (not `BLOCKED`).
- Changed/Deleted/New file lists are explicit.
- Negative Test table has a row for every security/bug-fix task with `Failed Before Fix? = YES` (with 2-line error) and `Passed After Fix? = YES`.
- Verbatim terminal output is present and ends with `startup OK`.

#### Check 2 — Verification Gate Green
- Every gate command in the verbatim output exited `0` (`pytest`: 0 failed, 0 errors, no `--ignore` flags; `ruff check src tests`: 0 errors).

#### Check 3 — Progressive Banned Pattern Check (Run by Orchestrator on Branch)
Run **diff check** on EVERY phase (zero newly added banned patterns in `git diff main...HEAD`), PLUS cumulative full-repo enforcement as each phase closes its domain:

```bash
# Always check git diff for newly introduced banned patterns (Phases 0-7)
python -c "
import subprocess, re, sys
diff = subprocess.check_output(['git', 'diff', 'main...HEAD', '--', 'src/autoclipper'], text=True, encoding='utf-8', errors='replace')
added = [l[1:] for l in diff.splitlines() if l.startswith('+') and not l.startswith('+++')]
banned = [r'subprocess\.(run|Popen|call|check_output)', r'os\.system\(', r'os\.startfile\(', r'webbrowser\.open\(', r'os\.symlink\(', r'\.innerHTML\b', r'verify\s*=\s*False']
hits = [l for l in added for p in banned if re.search(p, l)]
assert not hits, f'NEW BANNED PATTERNS IN DIFF: {hits[:10]}'
print('Diff banned-pattern check OK')
"
```
Cumulative full-repo enforcement (activate at and after each listed phase):
- Phase >= 1: Zero .innerHTML, zero fonts.googleapis, zero inline on*= in src/autoclipper/templates/.
- Phase >= 2: Zero os.symlink in src/autoclipper/.
- Phase >= 3: semgrep --config .semgrep.yml src/ --error exits 0 (covers subprocess.*, httpx.*, requests.*, urllib.request.*, shutil.which, yt_dlp.YoutubeDL, np.load without allow_pickle=False, os.startfile, webbrowser.open, ==/!= on tokens).
- Phase >= 4: Zero sqlite3.connect outside src/autoclipper/db.py and src/autoclipper/security/.

#### Check 4 — AST Syntax & Accurate Dead-File Check (Handles Subpackages & Relative Imports)
```bash
python -c "
import ast, pathlib, sys
root = pathlib.Path('src/autoclipper')
py_files = [p for p in root.rglob('*.py') if '__pycache__' not in p.parts]
modules = {}
for p in py_files:
    rel = p.relative_to(root.parent).with_suffix('')
    mod = '.'.join(rel.parts)
    if mod.endswith('.__init__'): mod = mod[:-9]
    modules[mod] = p
imported = set()
for mod, p in modules.items():
    tree = ast.parse(p.read_text(encoding='utf-8'), filename=str(p))
    pkg = mod if p.name == '__init__.py' else mod.rsplit('.', 1)[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names: imported.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            base = pkg
            if node.level > 1:
                parts = pkg.split('.')
                base = '.'.join(parts[:-(node.level - 1)])
            prefix = (f'{base}.{node.module}' if node.module else base) if node.level else (node.module or '')
            if prefix: imported.add(prefix)
            for a in node.names:
                if prefix: imported.add(f'{prefix}.{a.name}')
entry_stems = {'webapp', 'cli', '__init__', '__main__', 'startup_check', 'diagnostics'}
dead = []
for mod, p in modules.items():
    if p.stem in entry_stems: continue
    if not any(imp == mod or imp.startswith(mod + '.') for imp in imported):
        dead.append(f'{mod} ({p})')
assert not dead, f'DEAD MODULES: {dead}'
print(f'AST & import graph clean ({len(modules)} modules verified)')
"
```

#### Check 5 — Test Collection & Integrity
pytest tests/ --collect-only -q exits 0 with zero collection errors and zero --ignore flags.

#### Check 6 — Phase-Specific Spot Check
- Phase 0: autoclipper.__version__ == '1.0.0-rc1', PATH unchanged on import, ruff check src tests = 0, pytest tests/ -q = 0.
- Phase 1: index.html clean + /static/app.js & app.css exist + test_web_auth_xss.py passes.
- Phase 2: test_media_quarantine.py + test_trim_api.py pass + -map_metadata -1 present in render.py.
- Phase 3: .semgrep.yml exists and semgrep --config .semgrep.yml src/ --error exits 0.
- Phase 4: python -m autoclipper.webapp --dry-run-startup exits 0 + db.get_connection pragmas verified + test_account_isolation.py passes.
- Phase 5: Zero subprocess/Popen inside async def + test_async_routes.py & test_rerank.py pass.
- Phase 6: pytest tests/ --cov=autoclipper --cov-fail-under=80 -q exits 0.
- Phase 7: All 8 Final Release Gate commands exit 0.

| Check 1 | Check 2 | Check 3 | Check 4 | Check 5 | Check 6 | Verdict |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| PASS | PASS | PASS | PASS | PASS | PASS | PASS -> merge branch & spawn next phase |
| Any FAIL | — | — | — | — | — | FAIL -> discard branch & retry (max 2 retries, then STOP) |

---

### §D4 — FINAL GRADE A AUDIT (Run by Orchestrator After Phase 7 Merges)
Run all 12 checks verbatim on main:
1. ruff check src tests -> 0 errors.
2. pytest tests/ --cov=autoclipper --cov-fail-under=80 -q -> 0 failures, 0 errors, no --ignore.
3. pip-audit -r requirements.lock -> 0 unaccepted vulnerabilities.
4. bandit -r src/ -ll -> 0 Medium/High issues.
5. semgrep --config .semgrep.yml src/ --error -> 0 findings.
6. gitleaks detect --no-git --source . --exit-code 1 -> 0 leaks.
7. Docker check: docker-compose.yml binds 127.0.0.1:8000:8000, cap_drop: ["ALL"], no-new-privileges:true, read_only: true; Dockerfiles run as non-root clipper.
8. python -m autoclipper.webapp --dry-run-startup -> exits 0.
9. HTML hygiene check: 0 .innerHTML, 0 googleapis, 0 inline on*= in templates/index.html.
10. AST dead-module check (§D3 Check 4) -> 0 dead modules.
11. Version check: autoclipper.__version__ == "1.0.0-rc1" matches pyproject.toml.
12. 75-Control SECURITY.md tally: Every control from review.md §1.1 is PASS or formally documented N/A in security/accepted.md — zero FAIL or MISSING.

Signal: Only declare Grade A — READY FOR PRODUCTION when all 12 checks exit 0. Then instruct the user to run the independent 3-stage review.md prompt in a fresh session for final confirmation.

---

### §D5 — REMEDIATION_LOG.md Template
```markdown
# Clipper Remediation Log
- **Base Commit:** `<git rev-parse --short HEAD>`
- **Started:** `<ISO-8601 UTC>`
- **Target:** Grade A across Stage 1 (Security), Stage 2 (Code Quality), Stage 3 (Performance & Accuracy)

| Phase | Attempt | Verdict | Key Evidence | Timestamp |
| :---: | :---: | :---: | --- | --- |
| 0 | 1 | PENDING | — | — |

## Detailed Compliance Records
### Phase 0 — Attempt 1
- Check 1 (Report complete): PASS/FAIL —
- Check 2 (Gate green): PASS/FAIL —
- Check 3 (Banned patterns): PASS/FAIL —
- Check 4 (AST & no dead files): PASS/FAIL —
- Check 5 (Test collection): PASS/FAIL —
- Check 6 (Phase spot check): PASS/FAIL —
- **Verdict:** PASS / FAIL | **Merged:** YES / NO | **Next:** Spawn Phase 1 / Retry / STOP
```

---

### §D6 — Recommended Model Tiering & Quick-Start
| Role | Recommended Tier | Rationale |
| --- | --- | --- |
| Orchestrator | Pro / High-tier | Enforces compliance, interprets subtle gate failures, manages rollbacks |
| Phases 0, 2, 5, 6, 7 | Medium / Fast-capable | Exact file ranges, deterministic tests, mechanical gates |
| Phases 1, 3, 4 | Medium-High / High | Auth/CSRF/XSS refactor, 25+ wrapper call sites, OAuth PKCE + HMAC + DB |

Quick-Start: Save this file as OVERTURN_FINAL.md alongside review.md and SECURITY.md -> open a fresh Orchestrator session -> paste §D1 verbatim -> monitor REMEDIATION_LOG.md until §D4 outputs Grade A -> re-run the 3-stage review.md audit prompt once to independently confirm A / A / A.

---

## Appendix A — Grade A Criteria (Aligned to review.md 3-Stage Rubric)
| Stage | Grade A Requirement |
| --- | --- |
| Stage 1: Security | 75/75 SECURITY.md v1.0 controls PASS (or documented N/A in security/accepted.md). Zero FAIL/MISSING. bandit, semgrep, pip-audit, gitleaks all clean. |
| Stage 2: Code Quality | ruff check src tests = 0 errors. pytest tests/ = 0 failures (no --ignore). 0 dead modules. Single framing engine, banner renderer, rate limiter, pipeline runner, diagnostics module, and Ollama client. |
| Stage 3: Speed & Accuracy | 0 blocking calls in async def. Bounded persistent GPU queue (503 + Retry-After). Single-pass final encode. Shared candidate audio extraction. <= 3 LLM hook calls/clip. Chunked streaming I/O. Fixed window_s, rerank, ranges, meta.json, CTA hash cache, and UTC scheduler. |
| Coverage & Release Gate | pytest --cov=autoclipper --cov-fail-under=80 green; all 12 §D4 Final Audit checks exit 0. |

---

## Appendix B — Banned Patterns Quick Reference
| Banned Outside src/autoclipper/security/ | Required Replacement |
| --- | --- |
| subprocess.run / Popen / call / check_output | security.proc.run(...) / launch_sandboxed(...) |
| httpx.* / requests.* / urllib.request.* / http.client.* | security.http_client.request(...) |
| sqlite3.connect(...) (outside db.py) | autoclipper.db.get_connection(...) |
| Path(x) / untrusted_input | security.paths.safe_join(root, validated_name) |
| shutil.which(...) | security.proc.resolve_binary(...) |
| os.symlink(...) | os.link(...) or shutil.copy2(...) inside safe_join |
| np.load(path) | np.load(path, allow_pickle=False) |
| token_a == token_b / token_a != token_b | hmac.compare_digest(token_a, token_b) |
| yt_dlp.YoutubeDL(...) directly | validate_media_url + build_hardened_ytdlp_opts + security.proc.run |
| os.startfile(...) / webbrowser.open(...) | security.proc.run (verified output_dir only) / launch.bat |
| .innerHTML / inline on*= / Google Fonts CDN | textContent / DOM builders / /static/app.js / local fonts |
